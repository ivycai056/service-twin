# v22 PRD: Plant 5 unit build record (Rec 3 · Physical AI closed loop)

## Job to be done
A quality lead at Columbus Plant 5 (CVI and buy-off) needs to know, for any unit on the line or shipped,
what was done to it, what changed while it was built, and where a defect most likely came from, without
walking the floor with clipboards. **Wow moment:** a dealer finding on a shipped truck opens that unit's build
record, the AI agent ranks likely causes with cited evidence (a material change, an andon stop, a reading out of
spec on that shift), the lead confirms one, and the next units through that area are flagged for an extra CVI check.

## Scope
- One record per unit: route steps (frame weld, frame paint, mast weld, mast paint, mast assembly, truck
  assembly, CVI, touch-up and decal, ship) with shift, machine readings and andon stops. Read-only.
- 4M change points (method, material, machine, man): logging one flags the next 3 units through that area
  for an extra CVI check; the quality lead records pass or fail.
- Skills coverage: the plant's skills matrix crossed with today's absences; a warning when a safety-critical
  process has fewer than 2 proficient people present (plant's own target of 3 shown as a second line).
- Field findings from dealers (via Squint) linked to the unit's build record; the lead can add a CVI watch item.
- AI cause suggestion: ranks candidate causes from evidence on that unit; a person confirms or rejects.

## Out of scope
Writing to machine controls, changing the schedule, safety devices, discipline or individual performance use of
people data, real MES connection (SANDBOX by default), paint inspection by camera.

## Entities
Unit, RouteStep, AndonStop, ChangePoint, ChangeCheck, Process, Associate, Proficiency, Absence, FieldFinding,
WatchItem, CauseSuggestion.

## User stories
1. As the quality lead I open a unit and see every route step with shift, readings and stops.
   *Accept:* 12 seeded units; each step shows status, time, shift and readings; nothing editable.
2. As a line lead I log a change point. *Accept:* required fields validated; next 3 units through the area are
   flagged; it persists across restart; audit entry written.
3. As the quality lead I record an extra CVI check result. *Accept:* pass/fail with a note (required on fail);
   a fail creates a defect on that unit.
4. As the quality lead I see coverage warnings. *Accept:* marking an absence recalculates; warning names the
   process, not a person's performance.
5. As the quality lead I ask the agent for likely causes. *Accept:* every candidate cites evidence that exists on
   that unit; live model when a key is set, rules otherwise, labeled; I confirm or reject; nothing else changes.
6. As the quality lead I turn a dealer finding into a CVI watch item. *Accept:* watch item shows on upcoming units.

## External systems
| System | Mode in demo | Notes |
| --- | --- | --- |
| Plant MES (unit genealogy, route steps) | SANDBOX (`MES_MODE=SANDBOX`) | LIVE: `MES_BASE_URL`, `MES_API_KEY`, read-only GET |
| Plant OPC UA gateway (readings) | SANDBOX, inside the MES export | Read-only |
| Squint (dealer findings) | SANDBOX seed | Same pattern as v21 |
| LLM (cause suggestion) | LIVE if `ANTHROPIC_API_KEY` set, else rules fallback | Structured JSON, citations validated |
