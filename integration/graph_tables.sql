-- TMHNA knowledge graph: reference table design for the graph store inside the EIL (product to be chosen; not run by the demo).
-- Column types are written in Snowflake-style SQL as one option only; adapt them to whichever graph store TMHNA chooses.
-- The demo uses the same NODE / EDGE / QUARANTINE / OUTBOX shape in SQLite (integration/graph.py).
-- Raw extracts land in RAW_* schemas through the integration tools TMHNA already runs; the graph layer is
-- built from them. Writes back to systems of record go through the OUTBOX after a person approves.

CREATE DATABASE IF NOT EXISTS TMHNA_KG;
CREATE SCHEMA IF NOT EXISTS TMHNA_KG.RAW_SAP;        -- SAP ECC tables shared in (MARA, MAKT, MARC, MARD, STKO, STPO, EQUI, T001L)
CREATE SCHEMA IF NOT EXISTS TMHNA_KG.RAW_ISERIES;    -- plant as-built genealogy (nightly)
CREATE SCHEMA IF NOT EXISTS TMHNA_KG.RAW_DEALER;     -- Dynamics 365 Field Service entities per dealer
CREATE SCHEMA IF NOT EXISTS TMHNA_KG.RAW_TELEMATICS; -- filtered fault events from MyInsights and iWAREHOUSE
CREATE SCHEMA IF NOT EXISTS TMHNA_KG.RAW_SQUINT;     -- procedures, knowledge items and unanswered questions
CREATE SCHEMA IF NOT EXISTS TMHNA_KG.MDM;            -- dealers, fault code dictionary, platform code map, equivalences
CREATE SCHEMA IF NOT EXISTS TMHNA_KG.GRAPH;

-- Example raw tables (one per source object; columns kept in source naming)
CREATE TABLE IF NOT EXISTS TMHNA_KG.RAW_SAP.MARD (
  MATNR STRING, WERKS STRING, LGORT STRING, LABST NUMBER(13,3),
  _EXTRACTED_AT TIMESTAMP_TZ, _SOURCE_FILE STRING
);
CREATE TABLE IF NOT EXISTS TMHNA_KG.RAW_TELEMATICS.FAULT_EVENT (
  PLATFORM STRING, DEVICE_ID STRING, PLATFORM_CODE STRING, SEVERITY STRING, OCCURRED_AT TIMESTAMP_TZ,
  PAYLOAD VARIANT, _RECEIVED_AT TIMESTAMP_TZ
);
CREATE TABLE IF NOT EXISTS TMHNA_KG.RAW_DEALER.MSDYN_WORKORDER (
  DEALER_ID STRING, MSDYN_NAME STRING, PRIMARY_INCIDENT_TYPE STRING, TIME_CLOSED TIMESTAMP_TZ,
  PAYLOAD VARIANT, _EXTRACTED_AT TIMESTAMP_TZ
);

-- Graph layer
CREATE TABLE IF NOT EXISTS TMHNA_KG.GRAPH.NODE (
  ID          STRING NOT NULL PRIMARY KEY,   -- '<Type>:<key>', e.g. 'Component:100-2345B', 'Truck:T-1042'
  TYPE        STRING NOT NULL,               -- one of the 30 entity types in the spec
  KEY         STRING NOT NULL,
  PROPS       VARIANT,
  SRC_SYSTEM  STRING NOT NULL,               -- SAP_ECC, ISERIES, DYN_FS, MDM, MYINSIGHTS, IWAREHOUSE, SQUINT
  SRC_OBJECT  STRING NOT NULL,               -- e.g. 'MARD', 'msdyn_workorder'
  SRC_KEY     STRING,
  LOADED_AT   TIMESTAMP_TZ,
  STALE_AFTER TIMESTAMP_TZ                   -- set for nightly-synced data so agents do not treat it as current
);
CREATE TABLE IF NOT EXISTS TMHNA_KG.GRAPH.EDGE (
  SRC STRING NOT NULL, REL STRING NOT NULL, DST STRING NOT NULL,   -- e.g. Truck:T-1042 INCLUDES Component:100-2345
  PROPS VARIANT, SRC_SYSTEM STRING, SRC_OBJECT STRING,
  VALID_FROM TIMESTAMP_TZ, VALID_TO TIMESTAMP_TZ,                    -- time-bound links (device swaps, certifications)
  PRIMARY KEY (SRC, REL, DST)
);
CREATE TABLE IF NOT EXISTS TMHNA_KG.GRAPH.QUARANTINE (
  ID NUMBER AUTOINCREMENT, SRC_SYSTEM STRING, SRC_OBJECT STRING, RECORD VARIANT, RULE STRING, LOADED_AT TIMESTAMP_TZ
);
CREATE TABLE IF NOT EXISTS TMHNA_KG.GRAPH.OUTBOX (
  ID NUMBER AUTOINCREMENT, CREATED_AT TIMESTAMP_TZ, TARGET STRING, OPERATION STRING, PAYLOAD VARIANT,
  STATUS STRING DEFAULT 'queued', APPROVED_BY STRING, IDEMPOTENCY_KEY STRING, REF STRING
);

-- Access: row access policies scope dealers and customers, matching Entra ID groups mapped to roles.
CREATE ROW ACCESS POLICY IF NOT EXISTS TMHNA_KG.GRAPH.DEALER_SCOPE AS (DEALER_ID STRING) RETURNS BOOLEAN ->
  IS_ROLE_IN_SESSION('KG_CENTRAL') OR IS_ROLE_IN_SESSION('KG_DEALER_' || DEALER_ID);

-- Example traversal (spec question Q1): likely failing component on a truck reporting a fault
-- SELECT inc.DST AS component
-- FROM TMHNA_KG.GRAPH.EDGE dev
-- JOIN TMHNA_KG.GRAPH.EDGE emi ON emi.SRC = dev.DST AND emi.REL = 'EMITTED'
-- JOIN TMHNA_KG.GRAPH.EDGE typ ON typ.SRC = emi.DST AND typ.REL = 'OF_TYPE'
-- JOIN TMHNA_KG.GRAPH.EDGE ind ON ind.SRC = typ.DST AND ind.REL = 'INDICATES'
-- JOIN TMHNA_KG.GRAPH.EDGE inc ON inc.SRC = dev.SRC AND inc.REL = 'INCLUDES' AND inc.DST = ind.DST
-- WHERE dev.SRC = 'Truck:T-1042' AND dev.REL = 'HAS_DEVICE';
