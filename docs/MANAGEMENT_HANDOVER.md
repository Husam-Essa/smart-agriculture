# Agriculture handover for Management

Repository: https://github.com/Husam-Essa/smart-agriculture

Reviewer cases: [success](../scenarios/irrigation/scenario_success.json) and [unavailable](../scenarios/irrigation/scenario_unavailable.json). The files differ only in water allocation expiry. Success is 12 m³ required, 8 m³ recommended, OK, pending farmer approval. Unavailable is hold, STALE_DATA and no recommended amount. Fixed run time is 2026-12-05T10:42:00+02:00.

Start from a clean checkout with the README reviewer quick start. The interface offers Reset, Manual and Load JSON in the Irrigation scenario. The exact correlated trace is available from Agents or `/api/runs/{correlation_id}/trace`. Local mock evidence and screenshots are under `docs/screenshots/` and generated revision-stamped records under `handover-evidence/`.

| Agent | Role in both reviewed cases |
| --- | --- |
| A1 crop-monitoring | Validates reading values and freshness |
| A2 plant-health | Scores stress and records water deficit |
| A3 yield-prediction | Forecasts crop weight and harvest window |
| A4 resource-planning | Requests W3/E5 assessments and publishes the actual irrigation decision |
| A5 harvest-distribution | Consumes A3 and A4 outputs, requests a route and proposes residue pickup |

The mock event sample is generated from an actual run with `python -m tests.reviewer_evidence`. The R22 W3 water event uses `schema_version=3.0`, source `water.distribution-load`, target `agriculture`, event type `water.irrigation.availability`, relationship `R22`, and the validated WGS84 farm point. The A4 platform event `agriculture.irrigation.recommended` includes the current reading and partner message references. On hold, the payload omits `recommended_m3`.

| Partner | Agriculture direction and fixture | Local status | Joint status |
| --- | --- | --- | --- |
| Water | R22 W3 availability in; A4 assessment out; FIX-WATER-01 | MOCK + validation tests | PENDING credentials and service |
| Energy | R18 E1 supply in; A4 E5 capacity out; FIX-POWER-04 | MOCK + validation tests | PENDING credentials and service |
| Transportation | R07 T2 closures in; A5 T5 route out; FIX-MAP-01 | MOCK + route tests | PENDING shared geometry |
| Education | R25 A3 aggregate forecast out; ZONE-DEMO-01 | MOCK + schema tests | PENDING consumer acknowledgement evidence |
| Waste | R28 A5 organic pickup out; 50 kg local capacity | MOCK + failure tests | PENDING provider |
| Management | Five registrations, activity, platform decision, event posting and cursor polling | Local HTTP adapter test | PENDING approved directions, key and Hub URL |

No direct R13, R17 or R27 exchange belongs to Agriculture. No real equipment action is performed. A Hub HTTP 202 is recorded as storage acceptance only.

**Individual contributions:** The confirmed team roster and attributable contribution links were not supplied. Management must add one verifiable URL per member. Commit author names alone do not establish each person's work.

**External checks:** Separate Windows machine verification is PENDING. Private repository read access for Management is PENDING. Partner integration tests and final acceptance are PENDING. This note is ready for the team to send once those facts are confirmed.
