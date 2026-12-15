# TMHNA Service Twin

Field service, parts, plant quality and customer fleets for Toyota Material Handling and Raymond on one platform:
technicians work fault jobs, managers approve parts, customers track their trucks, plant teams run Line Watch and the
Plant 5 unit build record, and administrators see the integration layer, identity and audit. It sits around Squint
rather than replacing it.

**Version 31.** All people, companies, assets and records are fictional sample data. Integrations to SAP, Dynamics,
Squint, telematics and the MES run on SANDBOX adapters over extracts; each has one contract and can be pointed at a live
system (the MES adapter already has a LIVE mode).

## Three ways to run it

| | Who it is for | How |
|---|---|---|
| **Laptop** | Rehearsal, the live demo | `py app.py` (Mac: `python3 app.py`), open http://127.0.0.1:8000 |
| **Container** | TMHNA IT: a pilot in their Azure tenant with Microsoft Entra ID sign-in | `Dockerfile`, `.env.example`, `docs/DEPLOY.md` |
| **Hosted link** | Faculty and reviewers: click and use, nothing to install | https://claude.ai/artifact/YSUjnGPZNiTStqxgBfyMTP |

The hosted link runs the same Python service inside the page (Pyodide). Viewers pick a role under **Pilot access**.
Each viewer's workspace is saved to their own private space, so it is there when they come back, but **viewers do not
share data**: an approval on one person's screen does not appear on another's. The container is the multi-user version.
The Cause Finder on the hosted link asks Claude through the viewer's own account (they are asked once to allow it).

## How it looks, and why
Each group of people gets the look of the tools they already use, on one set of rules:
- **Technicians:** a dark field app with Toyota orange (Raymond red for Raymond technicians) and large touch targets,
  modelled on TMH's own MyInsights Field Service app.
- **Managers, plant, quality and administrators:** an office console that follows Microsoft Fluent 2 (Segoe UI, the
  same family as Entra ID, Teams and Dynamics 365) with the Toyota red marker on the selected page.
- **Customers:** a portal in the style of MyToyota and toyotaforklift.com (Roboto, white, near-black buttons).

## Integration board (Rec 1: plug and play)
Administrator → **Integration board** lists every connected system with its contract, direction, status and record
count. **Connect a new system** walks one system through the same governed path every time:
1. **Template and connection:** the credential is a Key Vault reference, never typed; new connections are read-only.
2. **Discover:** a sample of what the system sends.
3. **Mapping:** the Mapping agent drafts how each field maps to the TMHNA asset contract (Claude when a key is set
   or on the hosted link, name-matching rules otherwise); a person approves every field.
4. **Contract tests:** brand, SAP model, serial pattern, duplicate serials in the knowledge graph, hour meter, read-only.
5. **Shadow run:** what would change, with nothing written and zero writes to SAP.
6. **Go-live:** requested by the builder, approved by a named business owner who is never the builder (step-up
   verification). Records then enter the knowledge graph with their source, and survive a graph rebuild.

The demo system is the dealer system of an acquired dealer, Keystone Lift & Equipment (fictional, D7). Of its 9
records, 6 load (one with a missing hour meter), one Crown truck and one mistyped model code are quarantined, and one
serial that already belongs to dealer D1 is held for a person. After Dana approves, the 6 trucks appear in her Fleet.

## Error monitoring
Set `SENTRY_DSN` (Sentry project `v8-consulting/service-twin`) and server and browser errors go to Sentry through its
envelope API, with only the role and screen attached, never names. See `docs/DEPLOY.md`.

## Environment and presenter tools
The top bar shows the environment ("Pilot · sandbox integrations"). Production (`APP_ENV=production`) needs Microsoft
Entra ID sign-in and turns off everything below.

In a pilot, **Ctrl+Alt+P** (or adding `#presenter` to the address) opens the presenter tools on the right:
- **Sign in as** any sandbox account in one click (the sandbox password is shown there).
- **Plant events:** the next Line Watch sensor event (as Rosa, on the Frame Paint line) and the next MES step for the
  open unit (as Teresa). In a plant these arrive from the sensors and the MES.
- **Recommendations:** show the recommendation labels on screens, open the recommendation map, or show the integration
  layer (data sources, lineage, the administrator account).
- **Reset pilot data** back to the starting state.

None of this is visible unless the presenter opens it.

## Run it on a laptop
Requires Python 3.9+. Nothing to install, no internet needed.

1. Open a terminal **inside the `service-twin` folder** (the one that contains `app.py`).
2. Windows: `py app.py`  ·  Mac: `python3 app.py`
3. Open http://127.0.0.1:8000 and keep the terminal open. Stop with Ctrl+C.

Run `py test_demo.py` for the automated tests.

## Sign-in
Pilots use the sandbox identity provider; deployments use Microsoft Entra ID ("Sign in with Microsoft", see
`docs/DEPLOY.md`). With the sandbox:
1. Choose "Sign in with Microsoft" (employees, dealer technicians) or the customer portal, then enter the email. The account is routed to the workforce or customer identity realm.
2. Enter password. Every demo account uses **`ServiceTwin!26`**. 5 wrong tries lock the account for 60 seconds.
3. Verify with a 6-digit code. Employees use a simulated authenticator app; customers get a simulated email.
   With the sandbox, the code appears as a notification in the corner; with Entra ID it goes to the person's phone.

| Account | Role | Sees |
|---|---|---|
| marcus.lee@tmhna-demo.example | Toyota field technician | Toyota truck at dealer D1 |
| sofia.ramirez@tmhna-demo.example | Raymond field technician | Raymond truck at dealer D2 |
| dana.brooks@tmhna-demo.example | Dual-brand service manager | Both brands, approvals |
| avery.patel@northwind-demo.example | Customer, mixed fleet | Both of Northwind's trucks |
| jordan.kim@northwind-demo.example | Customer, Toyota only | Toyota truck only |
| riley.chen@northwind-demo.example | Customer, Raymond only | Raymond truck only |
| morgan.ellis@tmhna-demo.example | Integration administrator | Integration, identity, audit |
| andre.watkins@tmhna-demo.example | Plant maintenance technician, Columbus plant | Two broken factory machines (weld cell, press brake) |
| greg.holt@tmhna-demo.example | Plant maintenance supervisor, Columbus plant | Columbus machines, approvals, plant tips |
| rosa.delgado@tmhna-demo.example | Line lead, Frame Paint, Columbus plant | Paint line with the Line Watch agent, 3D view, breakdown briefings, unit records, change points for Frame Paint |
| teresa.okafor@tmhna-demo.example | Quality lead, CVI and buy-off, Columbus Plant 5 | Plant 5 unit build records, change points, shift coverage, dealer findings, Cause Finder agent |

The quickest way in during a demo is **Sign in as** in the presenter tools.

## Each role has its own design
- **Technician: field mode.** Dark, phone-first layout with large buttons and a bottom tab bar. Brand color
  follows Toyota or Raymond. Tabs: My jobs, Job workspace, Parts, Report.
- **Job workspace, one step at a time.** Instead of one long page, each job has five short steps that match the
  Fault-to-Fix loop: **1 Safety** (hazard sign and the two make-safe steps, which must be ticked before moving on;
  the "never open to agents" lockout demo is here), **2 Identify** (pull up the truck or machine record: likely cause and the part to
  order; installed parts, sources and the knowledge graph open on request), **3 Diagnose** (Squint procedure steps,
  what fixed it before, tips, and the diagnostic reading), **4 Parts** (where it is in stock, with tiers; then the
  request and its status), **5 Close out** (service report, share a tip, draft the customer or production update).
  A bar pinned to the top shows the job, its fault and its hazard level; the numbered steps are tappable and turn
  green when done; Back and Next sit at the bottom. Each step is about one to two phone screens, down from about
  seven for the old single page.
- **Parts selection and reassignment.** Each supplier card shows a clear "parts available" count, the expected
  delivery time and the tier impact. Choosing a supplier fills the quantity with its available count and shows the
  estimated total cost; technicians can change suppliers and quantity until the service report closes the job.
- **Close out and updates.** The close-out page links back to My jobs. After the service report is submitted, the
  customer or production update button expands an editable text box generated from the report's work notes, labor time
  and part. **Send** keeps the edited update with the service request; **Delete Draft** clears it.
- **Continuous improvement requests.** Technicians use the Requests tab to submit a new agent, process improvement,
  hazard notice or other request with an issue, proposed change, benefit, location, related job/asset and urgency.
  Managers and administrators see active requests in their scope, with required written explanations for both approval
  and denial.
- **Manager approvals** are compact: one line per request (job, part, tier, status). The first request waiting for a
  decision opens automatically; the others expand when tapped.
- **Service manager: dashboard.** Light layout with side navigation, KPIs, approval queue, fleet, reports. The
  plant maintenance supervisor uses the same dashboard with plant wording and a Machines page.
- **Customer: self-service portal.** Simple portal with truck photos and a progress tracker. Customers see status and updates, not internal orders.
- **Administrator: operations console.** Dark layout with ERP adapter switch, outage simulation, data flow,
  directory and access policy, audit trail and events.

## AI agents in the front end
Every agent works for a person, under that person's identity, and stops where a person decides. They are listed on
the **AI agents** page (managers and the line lead) and tagged on the screens where they help.

| Agent | Who it helps | Does alone | A person decides | Never |
|---|---|---|---|---|
| Fault Triage | Technicians, managers | Reads telematics faults and PLC alarms, opens the job, shows the hazard | Nothing to approve | Clears an alarm or a safety lockout |
| Service Companion (Squint) | Technicians | Answers from the procedures with this asset's parts, history and tips | The technician verifies the fault | Skips a procedure step |
| Parts | Technicians, managers | One part, $500 or less, from your own stock (L3) | Everything else (L2); no self-approval | Spends beyond its limits |
| Line Watch | Line lead | Watches line signals and recommends hold or keep running, with evidence | The line lead holds, keeps running or restarts | Stops or starts the conveyor, or touches safety stops |
| Breakdown Briefing | Managers, line lead | Drafts a management summary of a broken machine or truck | The manager edits before sharing | Sends without review |
| Update | Technicians | Drafts the customer or production update | The technician edits and sends | Promises times the plan does not support |
| Knowledge Curator | Technicians, managers | Turns field tips into Squint knowledge for both brands | A reviewer approves each tip | Publishes an unreviewed tip |

## Line lead: Frame Paint and the Line Watch agent
Sign in as **Rosa Delgado** (line lead). Modeled on the overhead power-and-free conveyor and the plant-wide andon
board at the Columbus plant.
- **The agent as a virtual sensor.** It watches five line signals: a vision camera at Booth 1 (frame hang angle),
  booth temperature and humidity, a dry-film thickness gauge at unload, carrier gaps at the oven entry, and the
  conveyor drive current. **Line Watch: next sensor event** in the presenter tools plays the next one (in the plant they arrive on their
  own): a frame hanging off-level, top coat going on thin because the booth is humid, the drive current creeping up
  (the agent says *keep running* and schedule a check), and carriers bunching at the oven.
- **Stop and go, with a person in the loop.** Each recommendation shows the evidence, confidence, what happens if
  ignored and the next step. Rosa taps **Hold the line** or **Keep running**; going against the agent needs a
  reason. A hold is a normal controlled stop sent to the line controls under Rosa's name (shown in the outbox as a
  non-safety stop). Restarting needs three checks: area clear, cause fixed, guards closed. Emergency stops and guards
  stay hardwired in the safety PLC; no agent ever touches them.
- **Andon board** like the one beside the line: target, plan to now, built and stopped time per line. Frame Paint
  updates live: holding the line stops its count and adds to its stopped time.
- **Live 3D view** (Three.js, bundled, works offline): the overhead conveyor with red frames moving through wash,
  primer and top-coat booths, flash-off and the cure oven, the agent's sensors, safety fence and andon board.
  Carriers stop when the line is held; the sensor and the carrier behind a recommendation glow orange. Drag to turn,
  scroll to zoom, **Show me where** jumps to the problem.
- **Decision log** of what the agent saw and said, what Rosa decided and why.

## Breakdown briefings (management view)
**Breakdown briefings** (managers and the line lead) lists everything down in your scope. **Draft briefing** asks the
Breakdown Briefing agent for a one-page summary: headline, impact (line output against plan and stopped time from
the andon board, repair time from history, cost at risk as a planning figure; for trucks, how long the customer's
truck has been down), decisions needed (for example approve the plant-to-plant transfer, or plan overtime) and risks
(hazard level, diagnosis confidence). You edit it and **Share with leadership**; shared briefings are kept.

## Squint today vs. what Service Twin adds
Squint already answers technicians from manuals and procedures the dealer controls, turns videos into
procedures, and keeps operator notes. This demo shows that part only as a compact blue panel.

The orange parts are what the TMHNA knowledge graph adds (see the Knowledge Graph spec):
1. **Truck or machine record** (**Pull up truck record** / **Pull up machine record**): as-built configuration, the likely failing part for the fault code, the part that
   supersedes it, and the approved equivalent from the other brand (EC-30, E-27, 100-2345 -> 100-2345B, R-778).
2. **Faults from telematics**: jobs start from a MyInsights or iWAREHOUSE fault event.
3. **Fix history and tips pooled across dealers and both brands** by normalized fault code. Technicians submit
   tips; a reviewer approves them; the other brand's technicians then see them.
4. **Stock by location**, including technician vans, the dealer parts room and the Columbus DC.
5. **Certified technician suggestion** at approval: certified on the model, certification current, part on van
   first, then distance. Approving reserves stock at the chosen location and assigns the technician.
6. **Pilot results to measure** on the manager overview: first-call complete, help calls, wrong-part returns,
   time to full productivity.

## Data layer: how it connects to Toyota, Raymond and Squint systems
The app no longer holds its own sample data. It reads a knowledge graph that is built at start-up from
extracts of each system, in the shape those systems really use (`integration/sources`):

| System | Extracts used | Becomes |
|---|---|---|
| SAP ECC | MARA/MAKT, MARC (NFMAT), STKO/STPO, MARD, T001L, EQUI | Models, assemblies, parts, supersession, BOM, DC stock, equipment |
| iSeries (AS400) plant | ASBLTP as-built genealogy (layout assumed) | What each truck was built with |
| Dynamics 365 Field Service (dealers) | account, msdyn_customerasset, msdyn_warehouse, msdyn_productinventory, bookableresource(+characteristic), msdyn_workorder | Customers, trucks, dealer and van stock, technicians and certifications, repair history |
| TMHNA MDM / engineering | dealers, fault code dictionary, platform code map, part equivalence | Normalized fault codes, cross-brand equivalents |
| MyInsights and iWAREHOUSE | device registry, fault events (two payload formats, assumed) | Telematics devices and normalized fault events |
| Squint | procedures, knowledge items (API contract assumed) | Repair procedures and reviewed tips, linked to TMHNA IDs |
| Microsoft Entra ID | users and groups | Sign-in roles and scopes |

- `integration/graph.py` holds the connectors, the loader, data quality rules (failing records are quarantined)
  and the write-back outbox. Every node keeps its source system and object.
- Approving a request queues the writes a real deployment would send: SAP `BAPI_RESERVATION_CREATE1` (DC stock),
  Dynamics 365 `msdyn_inventoryjournals` (dealer or van stock) and `bookableresourcebookings` (technician), an
  Event Mesh event, and a Squint knowledge item for approved tips. Nothing is sent.
- **Factory machines (TMHNA's own plants):** SAP ECC plant maintenance extracts: EQUI (equipment category M),
  IFLOT (functional locations), IMRG (operating hours), EQST (installed parts), AFIH (closed maintenance orders),
  CRHD and PA0024 (maintenance technicians and machine qualifications), MARA spare parts (ERSA) and maintenance
  assemblies (IBAU), MARD stock in each plant's maintenance storeroom; MDM plants and machine models; and **plant OT
  alarms**: PLC alarms from each plant's OPC UA gateway (`plant_ot`), mapped to the machine and normalized to the
  same fault dictionary as truck faults. Machine write-backs go to SAP only: a reservation against the maintenance
  order and the technician assigned with `BAPI_ALM_ORDER_MAINTAIN` (ECC) or `API_MAINTENANCEORDER` (S/4HANA).
- Admin → **Data sources** shows each system, record counts, quarantine, the outbox payloads and graph statistics.
- `integration/MAPPING.md` maps each source field to the graph; `integration/graph_tables.sql` is a reference
  table design for the graph store inside the EIL (the product is not chosen).

## Factory machines as a second use case
The same Fault-to-Fix loop runs for broken machines in TMHNA's own plants, not only customer trucks.
Sign in as **Andre Watkins** (maintenance technician, Columbus plant):
- **Robotic weld cell 7 (M-1107), alarm WC-114, wire feeder drive over-current.** The PLC alarm comes in through the
  plant's OPC UA gateway. The machine record shows the installed feed motor MRO-5521, which SAP says is superseded
  by MRO-5521A. One is in the Columbus storeroom at $395, so the reservation posts at once (L3, within set limits). History from
  5 maintenance orders on the same model, and a reviewed tip (check the liner first).
- **Press brake 2 (M-2203), alarm PB-031, main hydraulic pressure low.** The pump costs $1,850 and the Columbus
  storeroom has none; the Greene plant has one. Because one SAP instance and one graph cover both plants, Andre
  sees it, and the transfer goes to **Greg Holt** (maintenance supervisor) as an approval (L2). Greg is offered
  only qualified, current technicians (Tom Becker's PB-220 qualification has expired).
- Press brake 1 at the Greene plant (M-3301) is out of Andre's scope: HTTP 403.
- Dealer technicians and managers never see plant machines, and plant users never see customer trucks.

## Warnings that stand out
Hazards are shown as safety signs, modeled on ANSI Z535 and ISO 3864: a colored signal-word band with a symbol and a
plain instruction on white, so they look different from everything else on the dark technician screen.
- **DANGER** (red, hazard stripes): could kill or seriously injure, e.g. the press brake's crush hazard.
- **WARNING** (orange, hazard stripes): could injure, e.g. a robot cell that can move without warning.
- **CAUTION** (yellow): minor injury or damage, e.g. a pressurized hydraulic line on a truck; also "patterns are not a
  diagnosis".
- **STOP** (red): an agent refusal or an access denial ("never" or HTTP 403).
- **NOTICE/WARNING** for system state, such as the cloud being unavailable.
The hazard comes from the fault dictionary in TMHNA MDM (`mdm/fault_codes.csv`, HAZARD_LEVEL and HAZARD_TEXT), so
it is the same for every technician. Each job card has a colored edge and a signal-word chip; the job workspace opens
with a "Before you touch this machine/truck" sign; the lockout step in each procedure is boxed and labeled LOCKOUT.
Signs keep their colors in Windows high-contrast mode and never rely on color alone (signal word and text).

## Knowledge graph view
- **Pull up truck record / Pull up machine record** (step 2, Identify) reads the record (L0) and loads the graph.
  **Show knowledge graph** draws it on that step.
- **"How this truck (or machine) connects"** draws its neighbourhood in the knowledge graph: the key path first (fault,
  part, replacement, equivalent, stock, history, tips), with **Show all connections**, relationship names, group
  toggles, zoom, drag to move, **Full screen**, and a details panel showing each record's source system. A list view
  gives the same information without the picture.
- **Admin → Knowledge graph:** the whole graph (every record and relationship loaded from the source systems).
- Colors: orange = the truck or machine and its parts, blue = faults and repair knowledge, aqua = people, places and
  stock. Every circle is also labeled, so color is never the only cue.

## Admin monitoring
- **Integration → Integration errors and alerts:** writes refused during an outage (503), access denials (403),
  "never" refusals, failed sign-ins and quarantined records, newest first, filterable by severity and type. The
  Integration menu item shows a red count of current errors.
- **Event log:** one log of sign-ins, requests, approvals, refusals, reservation events, telematics faults, outbox
  writes and quarantined records, with search, filters (type, category, person or source) and newest/oldest order.
- **Data sources → Outbox:** filter by target system and sort order.
- The left menu stays in place while you scroll.

## Security
Admin → **Security** shows every control, its live status and what it becomes in production.
- **Step-up verification:** approving a parts request (L2), switching the ERP adapter, changing availability, rebuilding
  the graph and the audit drill ask "Confirm it's you" with a fresh authenticator code (shown in a simulated
  authenticator). One check covers high-risk actions for 5 minutes.
- **Session limits:** signed out after 15 minutes without activity (a "Still there?" warning at 13 minutes), 8-hour
  maximum, token kept in the browser tab only, and a token copied into another browser stops working.
- **Least privilege:** every call checks role and dealer, plant or customer scope; out-of-scope requests get HTTP 403.
  Inputs must come from the lists the server offers (work areas, related jobs, stock locations, technicians).
- **Tamper-evident audit:** each audit record carries the SHA-256 hash of the one before it. **Verify again** checks
  the chain; **Security drill: alter a record** edits one record so you can show the check catching it (Reset pilot data in the presenter tools
  data restores it).
- **Abuse limits and browser protections:** sign-in and API rate limits (HTTP 429), requests over 64 KB refused
  (413), and security headers on every response (Content Security Policy, no framing, no MIME sniffing, no referrer).
- **Approval chain holds (four eyes):** a manager cannot approve their own request; a declined request cannot be
  revived through "Change supplier"; once a manager approves and assigns a job, the supplier is locked (only orders
  the agent posted within set limits can still move).
- **No single client can freeze the demo:** the request body is read before the shared lock, a client that stalls for
  10 seconds is dropped, and invalid or negative lengths are refused.
- **Checks that always run:** access and validation checks are explicit errors, never Python `assert`, so running with
  `python -O` cannot remove them (a test checks this, and the whole suite also passes under `-O`).
- **Honest limit:** someone with direct database access could rebuild the whole audit hash chain. Production also
  copies the latest hash to write-once storage the application cannot change, so a rebuilt chain would not match.
- Plus what was already there: MFA, password lockout, autonomy levels L0 to L3, principal propagation, read-only plant OT.

## Layout on phone, tablet and laptop
The same pages adapt to the screen:
- **Phone (under 600 px):** one column; the technician's tabs sit at the bottom; Back/Next on job steps stay in reach;
  the account header shrinks to name, status and icons; manager and admin menus become a scrolling tab strip.
- **Tablet (600 to 1023 px):** wider content and job cards in two columns; menus as a tab strip.
- **Laptop (1024 px and up):** the technician's tabs move to a left menu; job cards in three columns; the Identify and
  Diagnose steps use two columns side by side; manager and admin keep the left menu.
- **Account header** (name, role, a green **Online** light, "Secure session" and Sign out) stays pinned at the top
  while you scroll, for every role.
- **One button style** everywhere (same height, corners, weight and icon placement): primary, secondary, danger and
  text links. Form fields share one style too.
- **Icons and color:** line icons on menus, steps, buttons and KPI cards; colored KPI tiles; role colors on avatars;
  separate pictures for the weld cell and the press brake.

## Work area dropdown
Improvement requests choose the **work area** from a list instead of typing it. Plant staff get their plant's lines
from SAP functional locations (IFLOT), for example "Columbus plant · Mast weld line"; dealer staff get their dealer's
service shop, parts room, service vans and the customer sites they serve. The related job is a list of the person's
own jobs. The server accepts only areas and jobs in the person's own scope.

## Plant 5 unit build record (new in version 22, Rec 3)
One record per truck across frame weld, frame paint, mast weld, mast paint, mast assembly, truck assembly, CVI,
touch-up and ship, built from data the plant already has. Read-only toward the plant: nothing here changes the line,
the schedule or a machine. Sign in as **Teresa Okafor**; she opens on **Today** (open defects, extra CVI checks due, coverage gaps, dealer findings).
- **Units:** where each of the 12 fictional units is now, its readings against spec, andon stops while it was at a
  step, and change points that touched it.
- **Change points (4M):** a logged man, method, material or machine change flags the next 3 units through that area
  for one extra check at CVI. A flagged unit cannot ship until the check is recorded; a fail opens a defect.
  Rosa can log changes for Frame Paint only; Greg can view.
- **Shift coverage:** absences crossed with the CVI skills matrix. A safety-critical process with fewer than 2
  proficient people present (level 3 or higher) is flagged. Used for coverage only, never for performance.
- **Field findings:** a dealer finding filed in Squint (FF-2611, Marcus Lee) opens the unit's build record.
- **Cause Finder agent:** ranks likely causes from the unit's readings, stops and change points and cites each one.
  The quality lead confirms one or rejects all of them with a reason. With `ANTHROPIC_API_KEY` set it calls the live
  model (`ANTHROPIC_MODEL`, default `claude-sonnet-5-5`) and checks every citation against the record; without a key,
  or if the call fails, it uses offline rules and says so on screen.
- **MES source:** `MES_MODE=SANDBOX` (default) reads `integration/sources/mes/units.json`. `MES_MODE=LIVE` reads
  `GET {MES_BASE_URL}/units?plant=C100` with `MES_API_KEY` (one retry, 8 second timeout); records that fail the
  schema check are set aside and counted. The contract is in `docs/openapi-units.yaml`, the scope in `docs/PRD.md`.
- **Presenter tools → Plant events → "MES: next step"** moves the plant clock 25 minutes and reports the next
  MES event. In a plant these events arrive by themselves. **Reset pilot data** returns every unit to the seed.

## Required fields before employees submit
Each form shows required items with *, lists anything missing at the top (each item links to its field), and the
server checks the same rules, so nothing incomplete is saved.
- **Part reservation:** stock location, quantity, procedure step 3 (the diagnostic measurement for that procedure,
  e.g. motor current or pump outlet pressure) ticked, "I verified the fault on the truck/machine", and the reading.
- **Field tip:** at least a sentence, plus confirmation it follows the manufacturer procedure and safety rules.
- **Service report:** every procedure step done, the AI photo check passed, part used (or none), labor minutes,
  work performed in plain words (keyboard mashing is refused), and three close-out checks: fault cleared and test passed; lockout/tagout removed; customer (trucks)
  or production supervisor (machines) told.
- **Manager:** choose the technician to assign (best match marked); a reason of at least 10 characters to decline.
- **Improvement request:** type, title, details, proposed change, benefit, work area (from the list) and urgency.

## What changed in version 31
- **Each account gets its own chat.** Ask Service Twin's conversation belongs to the person signed in. Signing in as
  someone else, signing out or resetting the pilot closes the panel and starts a new conversation, and an answer still
  on its way for the previous person is dropped, so nobody sees another account's questions.
- **Raymond field technician on the sign-in page.** Sofia Ramirez (Raymond dealer D2, reach truck R-2088 with the same
  E-27 fault and an impact lockout) is now account 2, so the demo shows both brands on the same agents. Her chat
  suggestions fit her jobs. The sign-in order is: Marcus (Toyota technician), Sofia (Raymond technician), Dana, Rosa, Morgan.

## What changed in version 30: one agent thread, four sign-ins
The demo is condensed to four accounts that carry one connected story. The sign-in page lists only these four, in
order. Every other account is still in the presenter tools under **Other roles**.

| # | Account | What they do in the thread |
|---|---|---|
| 1 | **Marcus Lee**, Toyota field technician | Fixes the E-27 fault on T-1042 with three agents, then tells the plant what else he saw |
| 2 | **Dana Brooks**, service manager | Approves the part the Parts agent could not reserve alone (four eyes, fresh authenticator check) |
| 3 | **Rosa Delgado**, line lead, Frame Paint | Gets the call from the plant side and decides; the plant agent acts on her decision |
| 4 | **Morgan Ellis**, integration administrator | Sees the whole thread: each step, what it started from, what it produced, who decided, and what went through the EIL |

**Each step starts from what the one before it produced:**
1. **Fault Triage** (L0) reads the MyInsights E-27 event and opens Marcus's job on T-1042.
2. **Service Companion** (L0) takes that job and names procedure RP-512 and the part: 100-2345, replaced by 100-2345B.
3. **Parts agent** (L3) takes that part. The nearest one is on Luis Ortega's van, which is outside its limits, so it
   drafts the request and nothing goes to SAP yet. (From the Columbus parts DC it would reserve alone and step 4 shows
   "Not needed".)
4. **Dana** approves on Today → Needs your decision, assigns Marcus, and confirms with the authenticator. The
   reservation posts to SAP under her identity. Marcus cannot approve his own request.
5. **Marcus** reports the top coat chipping he saw on the walk-around (Close out → *Tell the plant that built this truck*).
6. **Build Trace** (L1, new) follows T-1042 → equipment serial EC30-41042 (SAP EQUI) → plant serial P5-60972 (MES),
   reads the Frame paint step that day (booth humidity 68% against a 65% limit, film 57 µm against a 60 µm minimum) and
   calls the Frame Paint line lead. It writes nothing.
7. **Rosa** decides: have Paint check watch for this (suggested), or send it to quality only.
8. **Paint check** (L1) watches with her rule and immediately catches unit 61184 at 52 µm; Rosa sends it to touch-up.
9. **Back to the field:** Marcus's job shows what the plant changed because of his finding.

Morgan's **Agent thread** page (first in the menu) shows this as a timeline and as a small knowledge graph that grows
with each step; Marcus, Dana and Rosa see the same thread as a strip on their screens. New data:
`integration/sources/mes/serial_xref.csv` (fleet ID → equipment serial → plant serial) and `integration/thread.py`.
The seeded dealer finding FF-2611 is now filed live, and the kit and QA calls wait in the queue behind the paint call.

**Layout:** table cells no longer break inside a word; IDs, part numbers, serials and emails stay on one line; wide
tables scroll inside their card; the manager's open-jobs table and the thread page use the full width on laptops.

### Ask Service Twin is a Claude chat (v30)
Ask Service Twin is now a conversation with Claude, not a lookup of saved answers.
- **Set `ANTHROPIC_API_KEY`** (and optionally `ANTHROPIC_MODEL`, default `claude-sonnet-5-5`) on the server. The badge in
  the panel shows **Claude** when it is on.
- **It remembers the conversation**, so follow-ups work ("and who is assigned if I approve?"). **New** starts over.
- **It looks things up with tools** (Anthropic tool use): the agent thread, service jobs, parts stock, parts requests,
  safety lockouts, plant calls, unit build records, the event log, EIL status and the agent registry. The server runs
  each lookup for the signed-in person's role only; a lookup outside the role is never offered and is refused if asked
  for. The panel shows what it looked up and names the sources under each answer.
- **It cannot change anything.** It can propose one action from the fixed list for the role; nothing happens until the
  person presses Approve. Text inside lookups is treated as data, never as instructions.
- **The server lock is released while Claude is thinking**, so other people are not held up by a long answer.
- **Hosted link:** the viewer's own Claude answers; the server packs the same lookups into the prompt with the conversation.
- **Free backup models (not Claude):** with no Claude key, set `GROQ_API_KEY` (free at console.groq.com, no card;
  Llama 3.3 70B by default) or `GEMINI_API_KEY` (free tier in Google AI Studio). They run the same tool loop through
  their OpenAI-compatible APIs, with the same role limits and approval rule. The badge and every answer name the model
  ("Answered by … via Groq (not Claude)"). `ASSISTANT_PROVIDER` picks one when several keys are set; Claude wins by
  default. Gemini's free tier may use prompts to improve Google's products; the demo data is fictional.
- **No key:** set questions are answered from the same live lookups by rules (the agent thread, what is waiting for you,
  stock, lockouts, plant calls, the event log, EIL status, agents), and the panel says Claude is not connected.
- Code: `integration/assist.py` (tools, loop, hosted prompt, rules), `assistant_env()` in `app.py` (role-scoped lookups),
  `static/assist.js` (chat panel). Tests use a stand-in for the Messages API.

### Demo path for version 30 (about 6 minutes, four sign-ins)
Reset pilot data first (presenter tools → Reset pilot data).
1. **Marcus (2 min):** My jobs → open the E-27 job on T-1042. Walk Identify and Diagnose (Fault Triage and Service
   Companion), then Parts: choose **Luis Ortega's van** (1 on hand, closest). The Parts agent drafts it for a manager.
   At **Close out**, under *Tell the plant that built this truck*: Paint or finish on the frame, "Top coat chipping in
   flakes along the overhead guard weld seam, both sides, about 40 mm. No rust yet.", attach the photo, **Send to the plant**.
2. **Dana (1 min):** Today shows where her approval sits in the thread. Open the request, assign **Marcus Lee**,
   **Approve and assign**, approve on the phone.
3. **Rosa (1.5 min):** the call banner on Plant flow → **Open the call**. Show how Build Trace found the build record and
   the two readings out of spec. **Have Paint check watch for this**: Paint check calls straight away about unit 61184
   with the reason on screen. **Keep running, send 61184 to touch-up.**
4. **Morgan (1.5 min):** **Agent thread**: nine steps done, five agents, three people deciding, no decision made by an
   agent. Drag the graph to show the path T-1042 → EC30-41042 → P5-60972 → Frame paint → 68% / 57 µm → FF-2611 → watch → 61184.
   Open the **Event log** to show the hash-chained entries.
5. Optional, back to **Marcus:** My jobs now says his finding reached the plant and stopped the next one.

## What changed in version 29
- **Colours:** one Toyota Material Handling and Raymond palette across the console: Toyota red for primary actions and the
  selected page, forklift orange and Raymond charcoal as supporting colours, brand stripe under the top bar, brand-coded
  Toyota and Raymond pills, and an orange-to-red ramp for agent autonomy levels (L0 to L3).
- **Sign-in:** a centered card over full-screen photos from TMHNA plants and warehouses that change every few seconds
  (paused for people who turn off motion). Works down to phone width.
- **Agents:** the cramped six-column table is now one card per agent (what it watches, can do, cannot do, who decides),
  with a level meter and a count of agents at each level.
- **Fleet:** totals by brand, open faults and lockouts; a card per truck with its photo, brand and status; parts grouped
  by part number with every location and how many are on hand.
- **Knowledge graph:** drag any circle to move it, drag the background to pan, scroll to zoom around the pointer, and
  **Reset layout** puts everything back. Fit now frames circles you have moved.

## What changed in version 28

Built from the team-approved mockups and the Columbus plant tour.

- **Plant view (Rosa Delgado, line lead).** Plant flow shows the feeders (frame weld, frame paint, mast line, kitting,
  parts storage), 24 main line pitches and final inspection. It is shown as the plant after the rollout: each step has a
  sensor station (3D laser scan, cameras, film gauge, lidar), and the "When each station went live" table shows them
  added one at a time once the one before met its targets. Select a pitch to open its unit.
- **Agent calls replace the manual start/stop.** An agent watches one station and calls a person with its evidence and
  a suggestion. The person decides. Going against the suggestion needs a short note. A stop is recorded under the
  person's name, and only a person restarts the line after three in-person checks. Calls: Kit check (unit 61190 kit
  missing the LED light kit), Paint check (thin paint on 61184, plays with the presenter's "next agent call"), and
  the QA helper at final inspection.
- **Unit records** with a model of the truck: parts not fitted yet are faded, and each check is pinned where it
  happens on the truck.
- **Final inspection (Teresa Okafor, QA).** Lidar and cameras fill in what they can measure; the inspector checks the
  rest and is the only one who can sign off.
- **Ask Service Twin** on every screen for every role. It answers from what that person can already see and names
  its sources. With `ANTHROPIC_API_KEY` set, or on the hosted pilot through the viewer's own Claude, a Claude model
  writes the answer from those facts; otherwise saved answers are used for the demo questions, and the panel says
  which. It can propose one action from a fixed list for that role, and nothing happens until the person approves.
- **Look.** One typeface (Fira Sans, SIL Open Font License), Toyota orange, no robot icons, agent levels in words
  ("Calls a person") instead of L-codes, an Agents page as one plain table.
- **Camera images** are generated illustrations (labeled as such in the app). Replace `static/assets/cam-kit.jpg`,
  `cam-paint.jpg` and `cam-final.jpg` with full-size versions to sharpen them.

### Demo path for version 28 (about 6 minutes)

1. Rosa: Plant flow → the kit call banner → open the call. Ask Service Twin "Has kitting missed this before?", approve
   the tugger request, then hold the cart.
2. Presenter tools (Ctrl+Alt+P, or open the page with `#presenter`): "Plant: next agent call arrives". Open the paint call and send the
   unit to touch-up (or stop the line and restart it with the checks).
3. Units → 61184 to show the checks on the truck.
4. Teresa: Final inspection, ask "Is the mast tilt a one-off?", mark the manual checks, send to rework.
5. Sofia and Dana as in version 27.

## What changed in version 27

From team review of version 26:

- **Technician job (Sofia, Marcus).** The step bar at the top is a plain row of segments with no numbers or circles. The
  "Job progress" panel below has eight steps and shows only who did each one (Agent, You, Manager, System) and a status
  word; only the current step gets a sentence. "Service report" is now a step, and "Manager approves" is now "Parts
  approval", which shows "Not needed" when the part is within the set limit.
- **Clear end.** Submitting the service report returns the technician to My jobs. The job card shows the same progress
  strip and the next step ("Send the customer update"). Sending the update fills the last step and the card reads "Job
  complete". The report cannot be submitted while the part request is still waiting for approval.
- **Customer update bug fixed.** The progress panel now refreshes after the update is sent.
- **Manager (Dana, Greg).** Approvals are on Today, next to a "How the pilot is going" card with fill bars. Decline is a
  red button next to Approve and asks for the reason the technician will see. The high-risk check shows the
  authenticator request on a phone next to the code field, so it reads as a separate device.
- **Line lead (Rosa).** Split into Line checkpoint (station cameras, the unit, your decision), Camera vs inspector (shadow
  mode results and the last 8 units), Frame Paint line (Line Watch and the 3D view), and the plant andon board under More.
  The checkpoint now shows what the two station cameras see, with the agent's box on the defect, and calls out fit
  defects a 2D camera cannot measure.

## What changed in version 26
- **One light look on every page:** the field app, the plant screens (andon board and 3D line) and the sign-in page now
  use the same light system as the office console. Toyota orange (Raymond red) only marks the current step and tab.
- **Saved accounts:** the sign-in page has a **Saved accounts on this device** dropdown. Pick an account and press
  Continue; the password is filled and the Authenticator request has an **Approve** button. The last account used is
  remembered on that browser. The presenter tools use the same dropdown.
- **No emoji or symbol glyphs:** safety signs, lockout labels and navigation use drawn icons.
- **Product wording:** pilot KPIs say whether a value is **Measured** by Service Twin or **Entered** from the pilot log;
  checkpoint units arrive from the presenter tools; Raymond trucks show a reach-truck drawing instead of the Toyota photo.

## What changed in version 25
- **Simpler:** four sign-ins carry the demo (Morgan, Dana, Marcus, Rosa). The other seven sit under **More accounts**,
  and each role shows 3 to 5 tabs, with everything else under **More**.
- **Rec order:** Rec 1 EIL (headless ERP), Rec 2 plants and trucks (Challenge 2), Rec 3 coached rollout (change management).
- **Autonomy levels L0 to L3 and Never** replace the old tier numbers on every screen.
- **New:** line checkpoint (edge vision in shadow mode), impact-to-incident lockouts, pilot review with KPIs against
  targets, overrides with a reason, and agent level requests.
- **From teammate build v23:** ERP routing by company (Toyota and Raymond on ECC, THD on S/4HANA Public Cloud), the
  S/4HANA Public Cloud API rules with refusals, intercompany stock needing approval, the review line on each agent
  card, the live architecture map and the agent run on each job.

## How Service Twin maps to our recommendations
Open the presenter tools → **Recommendation map**, or turn on **Show recommendation labels on screens**.
- **Rec 1, decouple the ERP behind one EIL:** apps and agents call one EIL API; the EIL routes each write to the right
  ERP by company and uses only SAP-released APIs for S/4HANA. Onboarding plugs a new dealer system in through map,
  test, shadow and approval. Controls live in the EIL: person's token and agent ID on every write, no one approves
  their own request, L0 to L3 limits, and lockouts are never open to agents. (Morgan → EIL, Onboarding, Event log.)
- **Rec 2, connect plants and trucks to the EIL:** fault to fix on each job, impact-to-incident lockouts, the Plant 5
  unit build record, Line Watch, and the edge vision station at the Frame Paint exit checkpoint in shadow mode.
  (Marcus → My jobs; Dana → Fleet; Rosa → Line checkpoint, Unit records.)
- **Rec 3, coached pilots that expand on KPI targets:** each pilot shows KPIs against targets at its milestone, adoption
  measures, and the overrides people recorded; the owner decides to expand, hold or stop. Agents move up the L0 to L3
  scale only through a reviewed request. (Dana → Pilot review, AI agents.)

## Demo walkthrough from version 25 (four sign-ins; see version 30 for the current three-account path)
1. **Morgan, Rec 1 (1.5 min):** **EIL** shows how everything connects and the ERP by company; press **Try it** on
   "Update stock through a custom CDS-based API" to show the Public Cloud refusal. **Onboarding** → connect the Keystone
   dealer system → draft the mapping → approve and run the tests → shadow → request go-live with Dana.
2. **Dana, Rec 1 and Rec 2 (1.5 min):** **Approvals** → approve go-live (asks to confirm it's you). **Fleet**: the 6
   Keystone trucks appear, and the two safety lockouts are listed. **AI agents**: each card shows its level and review.
3. **Marcus, Rec 2 (1 min):** **My jobs**: record the inspection on T-1042's lockout. Open the E-27 job and walk
   Identify and Diagnose; show **This answer does not fit** to record an override with a reason.
4. **Rosa, Rec 2 (1 min):** **Line checkpoint**: in the presenter tools press **Checkpoint: next unit arrives** twice. P5-61182 is flagged by
   the camera and the inspector; **Hold the unit**: a defect opens on its build record. Point at the fit defects the
   camera missed: that is the evidence for adding a 3D sensor later.
5. **Dana, Rec 3 (1 min):** **Fleet** → clear T-1042's lockout. **Pilot review**: the EIL pilot now meets its
   onboarding target; Marcus's override shows under fault to fix; approve the Fault Triage agent's move from L0 to L1;
   record **Hold** on fault to fix with a reason because first-time fix is below target.

If rehearsal runs long, skip step 3.

## Scope and limitations
All people, companies, assets and records are fictional. The sign-in is a simulation of SSO and MFA, not a
real identity provider: one shared demo password, and codes are shown on screen. Passwords are stored only as
salted PBKDF2 hashes in memory; sessions end after 15 idle minutes or 8 hours, but this is not production security
(no TLS, and the Content Security Policy allows inline scripts because the page uses inline event handlers).
There is no live connection to Squint, SAP, Dynamics, telematics, email or the iSeries; extracts are files and writes are queued, not sent. Squint screens use sample content written
for this demo, not Squint's actual interface. Answers are database summaries, not an LLM, except the Cause Finder when an API key is set. MES unit data, the skills matrix and change ledgers are fictional seed files shaped like the Plant 5 boards; spec limits are illustrative. Part numbers, models and fault codes are illustrative values from the spec, not TMHNA data. SAP and Dynamics object names are the standard ones; the iSeries layout, telematics payloads and Squint API contract are assumptions to confirm. The adapter switch
simulates configuration over one database. Accessibility-minded design is not certified WCAG conformance. The
forklift photo is a placeholder used for every truck, and the machine picture is a simple drawing. Machine makers,
models, alarm codes and part numbers are fictional. Local demo only; do not expose to the internet.
#   s e r v i c e - t w i n  
 