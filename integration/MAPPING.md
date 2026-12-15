# Source-to-graph mapping

How each Toyota, Raymond and Squint source feeds the TMHNA knowledge graph in this prototype. Field names in
SAP and Dynamics 365 are the standard ones; every value is fictional. The iSeries layout, the telematics
payloads and the Squint API contract are assumptions to confirm with TMHNA and Squint.

| Source (system · object) | Becomes in the graph | Production connection |
|---|---|---|
| SAP ECC · MARA / MAKT (FERT, HALB, ERSA) | TruckModel, Assembly, Component nodes; brand from SPART, part family from MATKL, superseded status from MSTAE | SAP CPI / OData via Azure API Management; Snowflake share |
| SAP ECC · MARC.NFMAT | Component SUPERSEDED_BY Component | same |
| SAP ECC · STKO / STPO | TruckModel HAS_BOM_ITEM Assembly; Assembly CONTAINS Component | same |
| SAP ECC · MARD, T001L | InventoryPosition (part × DC storage location), OF_PART, HELD_AT | change events for stock |
| SAP ECC · EQUI | Truck identity (equipment number), matched on serial | same |
| iSeries · ASBLTP (as-built) | Truck INCLUDES Component (with assembly), engineering change level, build plant and date | nightly extract; flagged up to 24 h old |
| Dynamics 365 FS · account, msdyn_customerasset | Customer, Truck (fleet ID, site, hour meter), OWNED_BY, SERVED_BY | Dataverse Web API / Synapse Link |
| Dynamics 365 FS · msdyn_warehouse, msdyn_productinventory | Location (dealer parts room, technician vans), InventoryPosition | same |
| Dynamics 365 FS · bookableresource, bookableresourcecharacteristic | Technician, WORKS_AT, CERTIFIED_ON (with expiry), HAS_VAN | same |
| Dynamics 365 FS · msdyn_workorder (closed) | ServiceOrder OF_FAULT, REPLACED, FOR_MODEL, AT_DEALER | on close |
| MDM · dealers, fault codes, platform code map, part equivalence | Dealer, FaultCode INDICATES Component, normalized codes, EQUIVALENT_TO (approver required) | Snowflake tables owned by MDM and engineering |
| MyInsights / iWAREHOUSE · device registry, fault events | TelematicsDevice, Truck HAS_DEVICE, FaultEvent EMITTED, OF_TYPE (normalized) | filtered fault events through AWS SNS/SQS |
| Squint · procedures, knowledge items | RepairProcedure COVERS Assembly, KnowledgeItem ADDRESSES FaultCode | Squint REST API (to confirm) |
| Entra ID · users, groups | Roles and scopes for sign-in (not graph nodes) | Microsoft Graph; SSO with MFA |

## Data quality rules applied on load
Failing records go to quarantine, not into the graph (Admin → Data sources):
- Every truck has one model, one brand and one as-built configuration (matched by serial across SAP, iSeries and the dealer system).
- Every telematics device maps to exactly one truck. *Demo: device D-99999 is quarantined.*
- Every fault event has a code in the normalized dictionary. *Demo: MyInsights code TILT-99 is quarantined.*
- Every EQUIVALENT_TO link has an engineering approver.
- Supersession chains end in an active part and never loop.
- Every knowledge item links to an existing TMHNA ID.

## Writes back to systems of record (outbox)
Only after a person approves:
- Parts from the DC: SAP `BAPI_RESERVATION_CREATE1` through SAP CPI.
- Parts from a dealer parts room or a van: Dynamics 365 Field Service `msdyn_inventoryjournals`.
- Technician assignment: Dynamics 365 Field Service `bookableresourcebookings`.
- Event: `tmhna.service.parts.reserved` on SAP Event Mesh.
- Approved field tip: Squint knowledge item (API contract to confirm), plus a KnowledgeItem node in the graph.

In the demo these are queued and shown with their payloads; nothing is sent.

## To change the demo data
Edit the files in `sources/`, then use **Re-run extracts and rebuild graph** on the admin Data sources page.
Requests, tips and the outbox are kept.

## Plant machines (TMHNA's own factories)

| Source | Field(s) | Graph |
|---|---|---|
| SAP ECC EQUI (EQTYP = M) | EQUNR, SERGE, SWERK, TPLNR, EQKTX, HERST, TYPBZ, BAUJJ | `Machine` (id M-xxxx), `INSTANCE_OF` → `MachineModel`, `MAINTAINED_BY` → `Plant` |
| SAP ECC IFLOT | TPLNR, PLTXT | Machine location text (functional location) |
| SAP ECC IMRG | EQUNR, POINT = OPHRS, READG | Machine operating hours |
| SAP ECC EQST (equipment BOM) | EQUNR, assembly, component | `Machine INCLUDES Component` {assembly, installed} |
| SAP ECC MARA (IBAU, ERSA) | MATNR, MAKTX, MATKL, MSTAE | Maintenance assemblies (`Assembly`) and spare parts (`Component`) |
| SAP ECC T001L / MARD (LGORT MRO*) | WERKS, LGORT, LABST | `Location` kind storeroom, `InventoryPosition` |
| SAP ECC AFIH (closed PM orders) | AUFNR, TYPBZ, WERKS, FECOD, MATNR, ISMNW, IDAT2 | `ServiceOrder` → `OF_FAULT`, `FOR_MODEL`, `AT_PLANT`, `REPLACED` |
| SAP ECC CRHD, PA0024 | PERNR, NAME, WERKS, UPN; QUALI, EXPIRES | `Technician` (PM-pernr) `WORKS_AT Plant`, `CERTIFIED_ON MachineModel` |
| MDM plants, machine_models | WERKS, NAME, LAT/LON, storeroom lead time; TYPBZ, NAME, MAKER | `Plant`, `MachineModel` |
| MDM fault_codes (HAZARD_LEVEL, HAZARD_TEXT) | Signal word and instruction | Hazard shown before work starts |
| Plant OT asset_map | CONTROLLER_ID, OPCUA_NODE, EQUNR | `Controller` (PLC), `Machine HAS_DEVICE Controller` |
| Plant OT opcua_alarms (OPC UA AlarmConditionType) | SourceNode, ConditionName, Severity, Time | `FaultEvent` → `OF_TYPE FaultCode` (through fault_code_map, platform "OPC UA") |

Write-back for machines goes to SAP only: `BAPI_RESERVATION_CREATE1` / `API_RESERVATION_DOCUMENT_SRV` against the
maintenance order (PMxxxxxxx), and `BAPI_ALM_ORDER_MAINTAIN` / `API_MAINTENANCEORDER` to assign the technician.
Nothing is ever written to a PLC.
